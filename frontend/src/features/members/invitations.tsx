import { Alert, Button, Form, Input, Select, Space, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { useRecords } from "../../shared/api/client";
import { QueryContent } from "../../shared/ui/QueryContent";
import { DeleteAction, Editor } from "../../shared/ui/adminForms";
import { type EmailSettings, languages, providerOptions, settingsPath, templateOptions } from "../dashboardMail/options";
import type { Project } from "../projects/projectContext";
import { authenticatedRequest, type Session } from "../session/session";
import { ProjectAccessFields } from "./members";

type Grant = { project_id: string; project_name: string; role: string };
type Selection = { project_id: string; provider_revision_id: string; template_version_id: string | null; locale: string };
type Invitation = { id: string; email: string; projects: Grant[]; generation: number; status: string; delivery_status: string; selection: Selection; expires_at: string };
type InputValues = { email: string; projects: Grant[]; provider: string; template: string; locale: string };

export function Invitations({ session, projects, selected }: { session: Session; projects: Project[]; selected?: string }) {
  const query = useRecords<Invitation[]>("/invitations");
  const [dialog, setDialog] = useState<Invitation | "new">();
  const resend = dialog === "new" ? undefined : dialog;
  const first = projects.find(p => p.id === selected)?.id ?? (projects.length === 1 ? projects[0].id : undefined);
  const [ids, setIds] = useState<string[]>([]);
  const [source, setSource] = useState<string>();
  const scope = ids.length === 1 ? ids[0] : source;
  function open(item?: Invitation) {
    setDialog(item ?? "new");
    setIds(item ? item.projects.map(p => p.project_id) : first ? [first] : []);
    setSource(item?.selection.project_id);
  }
  const rows = query.data?.data?.filter(i => !selected || i.projects.some(p => p.project_id === selected)) ?? [];
  return <>
    <div className="section-heading" style={{ marginTop: 28 }}>
      <Typography.Title level={3}>Invitations</Typography.Title>
      <Space wrap><Button onClick={() => query.refetch()}>Refresh invitations</Button>
        <Button type="primary" onClick={() => open()}>Invite by email</Button></Space>
    </div>
    <QueryContent query={query}>
      <Table<Invitation> rowKey="id" dataSource={rows} scroll={{ x: 780 }} pagination={{ hideOnSinglePage: true }}
        locale={{ emptyText: "No invitations yet" }} columns={[
          { title: "Recipient", dataIndex: "email" },
          { title: "Project access", render: (_, item) => item.projects.map(p => <div key={p.project_id}>{p.project_name} · {p.role.replace("_", " ")}</div>) },
          { title: "Invitation", render: (_, item) => <Tag color={item.status === "accepted" ? "green" : "default"}>{item.status}</Tag> },
          { title: "Email", render: (_, item) => item.delivery_status.replaceAll("_", " ") },
          { title: "Expires", render: (_, item) => new Date(item.expires_at).toLocaleDateString() },
          { title: "", render: (_, item) => ["pending", "expired"].includes(item.status) && <Space>
            <Button onClick={() => open(item)}>Resend</Button>
            <DeleteAction title="Revoke" text="The invitation link will stop working." onConfirm={async () => {
              await authenticatedRequest(session, "/invitations/" + item.id + "/revoke", "POST", { generation: item.generation });
              await query.refetch();
            }} /></Space> },
        ]} />
    </QueryContent>
    {dialog && <Editor<InputValues> title={resend ? "Resend invitation" : "Invite by email"} close={() => setDialog(undefined)}
      description={resend ? "Sending again invalidates the previous link." : "Access starts after acceptance. The link expires in 72 hours."}
      submitLabel={resend ? "Resend invitation" : "Send invitation"} submitDisabled={!scope}
      initial={{ projects: [{ project_id: first ?? "", project_name: "", role: "viewer" }] }}
      onValuesChange={(changed, values) => {
        if (!changed.projects) return;
        const next = values.projects.map(p => p?.project_id).filter(Boolean);
        if (next.join() !== ids.join()) { setIds(next); setSource(undefined); }
      }}
      submit={async values => {
        const selection = { project_id: scope, provider_revision_id: values.provider, template_version_id: values.template === "builtin" ? null : values.template, locale: values.locale };
        if (resend) await authenticatedRequest(session, "/invitations/" + resend.id + "/resend", "POST", { generation: resend.generation, selection });
        else await authenticatedRequest(session, "/invitations", "POST", { email: values.email, projects: values.projects.map(({ project_id, role }) => ({ project_id, role })), selection });
        await query.refetch();
      }}>
      {resend ? <p>{resend.email} · {resend.projects.map(p => p.project_name).join(", ")}</p> : <>
        <Form.Item name="email" label="Email address" rules={[{ required: true, type: "email" }]}><Input type="email" autoComplete="off" /></Form.Item>
        <ProjectAccessFields projects={projects} />
      </>}
      {ids.length > 1 && <Form.Item label="Settings from"><Select aria-label="Settings from" value={source} placeholder="Choose a project" onChange={setSource}
        options={projects.filter(p => ids.includes(p.id)).map(p => ({ label: p.name, value: p.id }))} /></Form.Item>}
      {scope && <DeliveryFields key={scope + ids.join()} scope={scope} ids={ids} previous={resend?.selection} />}
    </Editor>}
  </>;
}

function DeliveryFields({ scope, ids, previous }: { scope: string; ids: string[]; previous?: Selection }) {
  const query = useRecords<EmailSettings>(settingsPath(scope));
  const data = query.data?.data;
  const form = Form.useFormInstance();
  const selected = Form.useWatch("template", form);
  if (!data) return <QueryContent query={query}>{null}</QueryContent>;
  const available = { ...data, providers: data.providers.filter(p => !p.project_id || ids.length === 1),
    templates: data.templates.filter(t => ids.every(id => t.project_ids.includes(id))) };
  const providers = providerOptions(available);
  const templates = templateOptions(available);
  const provider = previous?.provider_revision_id ?? data.effective.invitation_provider_id;
  const template = (previous ? previous.template_version_id : data.effective.template_version_id) ?? "builtin";
  const version = available.templates.find(t => t.id === selected);
  const validProvider = providers.some(p => p.value === provider);
  const validTemplate = templates.some(t => t.value === template);
  return <div style={{ marginTop: 16 }}>
    {!providers.length ? <Alert type="warning" message="No shared email provider. Configure one or send separate invitations." /> :
      ((!validProvider && provider) || !validTemplate) && <Alert type="warning" message="A saved revision is unavailable. Choose a replacement." />}
    <Form.Item label="Invitation provider" name="provider" preserve={false} initialValue={validProvider ? provider : undefined} rules={[{ required: true }]}>
      <Select placeholder="Choose a provider" options={providers} />
    </Form.Item>
    <div className="form-grid">
      <Form.Item label="Invitation template" name="template" preserve={false} initialValue={validTemplate ? template : undefined} rules={[{ required: true }]}>
        <Select options={templates} onChange={value => form.setFieldValue("locale", available.templates.find(t => t.id === value)?.locale ?? "en")} />
      </Form.Item>
      <Form.Item label="Invitation language" name="locale" preserve={false} initialValue={previous?.locale ?? data.effective.locale ?? "en"} rules={[{ required: true }]}>
        <Select disabled={!!version} options={version ? [{ value: version.locale, label: version.locale }] : languages} />
      </Form.Item>
    </div>
  </div>;
}
