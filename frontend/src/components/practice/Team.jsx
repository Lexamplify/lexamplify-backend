import { useState } from 'react';
import { Confirm, Modal } from '../dochub/ui.jsx';
import { fmtAgo } from '../dochub/format.js';
import { PIcon } from './icons.jsx';
import { ApiError, doneWith, pr } from './api.js';
import { usePractice } from './ctx.js';
import { Avatar, Card, ErrText, ErrorBox, Field, Loading, PageHead, Toggle, useAsync } from './widgets.jsx';
import { emptyToNull, plural } from './util.js';

const ROLE_HELP = {
  senior: 'Sees every case, creates cases and accounts, runs all reports and settings.',
  junior: 'Records proceedings and notes on assigned cases, uploads documents.',
  staff: 'Appointments, client details, document filing and a few reports.',
};

// A custom role's key is `custom:<id>`; its permissions follow a base tier. The
// hint for any role key is the help text of its base tier.
const roleHint = (meta, key) => {
  const o = (meta?.roles || []).find((r) => r.key === key);
  return ROLE_HELP[(o && o.base_role) || key] || '';
};

// ── Custom roles: a firm names its own roles, each mapped to a permission tier ──
function RoleRow({ r, onSaved }) {
  const { toast } = usePractice();
  const [label, setLabel] = useState(r.label);
  const [base, setBase] = useState(r.base_role);
  const [busy, setBusy] = useState('');
  const [del, setDel] = useState(false);
  const dirty = label.trim() !== r.label || base !== r.base_role;
  const save = async () => {
    if (!label.trim()) { toast('Give the role a name.', { tone: 'bad' }); return; }
    setBusy('save');
    try { await pr.patch(`/roles/${r.id}`, { label: label.trim(), base_role: base }); toast('Role updated'); onSaved(); }
    catch (e) { toast(doneWith(e), { tone: 'bad' }); } finally { setBusy(''); }
  };
  const remove = async () => {
    setBusy('del');
    try { await pr.del(`/roles/${r.id}`); toast('Role removed'); setDel(false); onSaved(); }
    catch (e) { toast(doneWith(e), { tone: 'bad' }); setDel(false); } finally { setBusy(''); }
  };
  return (
    <>
      <div className="pr-item" style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 160px' }}>
          <Field label="Role name"><input className="dh-input" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} /></Field>
        </div>
        <div style={{ flex: '0 0 170px' }}>
          <Field label="Permission level"><select className="dh-select" value={base} onChange={(e) => setBase(e.target.value)}>
            <option value="senior">Senior Advocate</option><option value="junior">Junior Advocate</option><option value="staff">Office Staff</option>
          </select></Field>
        </div>
        <button type="button" className="dh-btn primary sm" onClick={save} disabled={!dirty || !!busy}>{busy === 'save' ? 'Saving…' : 'Save'}</button>
        <button type="button" className="dh-btn ghost sm" onClick={() => setDel(true)} disabled={!!busy}>Delete</button>
        <span className="pr-muted" style={{ flexBasis: '100%', fontSize: 12 }}>
          {plural(r.member_count || 0, 'member')} · acts as {ROLE_HELP[base] ? base.charAt(0).toUpperCase() + base.slice(1) : base}
        </span>
      </div>
      {del ? (
        <Confirm title={`Delete “${r.label}”?`} danger confirmLabel="Delete" busy={busy === 'del'} onConfirm={remove} onCancel={() => setDel(false)}>
          {r.member_count ? `${plural(r.member_count, 'member')} shown as “${r.label}” will revert to the ${ROLE_HELP[base] ? base : 'base'}-tier name. Their access does not change.` : 'This role is not in use.'}
        </Confirm>
      ) : null}
    </>
  );
}

function RolesManager({ onClose }) {
  const { toast, reloadMe, reloadMembers } = usePractice();
  const q = useAsync((signal) => pr.get('/roles', null, signal), []);
  const roles = q.data?.roles || [];
  const [label, setLabel] = useState('');
  const [base, setBase] = useState('junior');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const refresh = () => { q.reload(); reloadMe(); reloadMembers(); };
  const add = async (e) => {
    e.preventDefault();
    if (!label.trim()) { setErr('Give the role a name.'); return; }
    setBusy(true); setErr('');
    try { await pr.post('/roles', { label: label.trim(), base_role: base }); setLabel(''); setBase('junior'); toast('Role added'); refresh(); }
    catch (e2) { setErr(doneWith(e2)); } finally { setBusy(false); }
  };
  return (
    <Modal title="Custom roles" onClose={onClose}
      footer={<button type="button" className="dh-btn ghost" onClick={onClose}>Done</button>}>
      <p className="pr-note" style={{ marginTop: 0 }}>
        Name your own roles — “Associate”, “Paralegal”, “Of Counsel”. Each one acts with the permissions of a built-in level (Senior, Junior or Office Staff); only the name your team sees changes.
      </p>
      <form onSubmit={add} style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap', marginBottom: 12 }}>
        <div style={{ flex: '1 1 160px' }}>
          <Field label="New role name"><input className="dh-input" value={label} onChange={(e) => { setLabel(e.target.value); setErr(''); }} placeholder="e.g. Associate" maxLength={60} /></Field>
        </div>
        <div style={{ flex: '0 0 170px' }}>
          <Field label="Permission level" hint={ROLE_HELP[base]}><select className="dh-select" value={base} onChange={(e) => setBase(e.target.value)}>
            <option value="senior">Senior Advocate</option><option value="junior">Junior Advocate</option><option value="staff">Office Staff</option>
          </select></Field>
        </div>
        <button type="submit" className="dh-btn primary" disabled={busy}>{busy ? 'Adding…' : 'Add role'}</button>
      </form>
      <ErrText>{err}</ErrText>
      {!q.data ? (q.error ? <ErrText>Could not load roles.</ErrText> : <Loading />) : (
        roles.length ? (
          <div style={{ display: 'grid', gap: 8 }}>{roles.map((r) => <RoleRow key={r.id} r={r} onSaved={refresh} />)}</div>
        ) : <p className="pr-note">No custom roles yet. Add one above and it appears in the role picker when you add or edit a member.</p>
      )}
    </Modal>
  );
}

function AddMember({ onClose, onSaved }) {
  const { meta, toast } = usePractice();
  const [f, setF] = useState({ name: '', email: '', phone: '', role: 'junior', password: '' });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [link, setLink] = useState(null);
  const [made, setMade] = useState(null);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const gen = () => { const a = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'; const v = crypto.getRandomValues(new Uint32Array(10)); setF((s) => ({ ...s, password: [...v].map((x) => a[x % a.length]).join('') })); };
  const submit = async (e, linkExisting = false) => {
    e?.preventDefault();
    if (!f.email.trim()) { setErr('Enter their email address.'); return; }
    setBusy(true); setErr('');
    try {
      const r = await pr.post('/members', { ...emptyToNull(f), link_existing: linkExisting });
      onSaved(); if (r.managed) setMade({ email: f.email.trim(), password: f.password, name: f.name }); else { toast('Added to your practice'); onClose(); }
    } catch (e2) {
      if (e2 instanceof ApiError && e2.extra?.code === 'EXISTS') setLink(e2.extra.existing_name || 'this person'); else setErr(doneWith(e2));
    } finally { setBusy(false); }
  };
  const copy = async (t) => { try { await navigator.clipboard.writeText(t); toast('Copied'); } catch { toast('Could not copy. Select the text and copy it.', { tone: 'bad' }); } };

  if (made) {
    return (
      <Modal small title="Account created" onClose={onClose} footer={<button type="button" className="dh-btn primary" onClick={onClose}>Done</button>}>
        <p style={{ marginTop: 0 }}>Give {made.name || 'them'} these sign-in details. <b>Nothing has been emailed.</b> They should change the password after their first sign-in.</p>
        <dl className="pr-kv" style={{ gridTemplateColumns: '90px minmax(0,1fr)' }}>
          <dt>Email</dt><dd className="pr-mono">{made.email}</dd>
          <dt>Password</dt><dd className="pr-mono">{made.password}</dd>
        </dl>
        <div className="pr-actions" style={{ marginTop: 12 }}><button type="button" className="dh-btn ghost sm" onClick={() => copy(`Email: ${made.email}\nPassword: ${made.password}`)}><PIcon name="copy" />Copy both</button></div>
      </Modal>
    );
  }
  return (
    <Modal small title="Add a team member" onClose={busy ? () => {} : onClose}
      footer={(<><button type="button" className="dh-btn ghost" onClick={onClose} disabled={busy}>Cancel</button>{link ? <button type="button" className="dh-btn primary" onClick={(e) => submit(e, true)} disabled={busy}>Add {link} to my practice</button> : <button type="submit" form="pr-add-member" className="dh-btn primary" disabled={busy}>{busy ? 'Adding…' : 'Add member'}</button>}</>)}>
      <form id="pr-add-member" onSubmit={submit} noValidate>
        <ErrText>{err}</ErrText>
        {link ? <div className="dh-banner" style={{ marginBottom: 12 }}><PIcon name="info" /><div className="body"><b>{f.email}</b> already has a LexAmplify account. You can add them to your practice and they will keep their own password.</div></div> : null}
        <Field label="Email" required><input className="dh-input" type="email" value={f.email} onChange={(e) => { set('email')(e); setLink(null); }} autoFocus maxLength={160} /></Field>
        <Field label="Full name" hint="Needed for a new account."><input className="dh-input" value={f.name} onChange={set('name')} maxLength={120} /></Field>
        <Field label="Role" hint={roleHint(meta, f.role)}><select className="dh-select" value={f.role} onChange={set('role')}>{meta.roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</select></Field>
        <Field label="Phone (optional)"><input className="dh-input" value={f.phone} onChange={set('phone')} inputMode="tel" maxLength={30} /></Field>
        {!link ? (
          <Field label="Temporary password" hint="At least 8 characters. Only needed if they do not have an account yet.">
            <div style={{ display: 'flex', gap: 8 }}><input className="dh-input" value={f.password} onChange={set('password')} autoComplete="new-password" maxLength={100} /><button type="button" className="dh-btn ghost" onClick={gen}>Generate</button></div>
          </Field>
        ) : null}
      </form>
    </Modal>
  );
}

const LEVEL_LABEL = { view: 'Can view', edit: 'Can view & edit' };

// Granular access: hand ONE teammate view/edit on a single case, on top of
// their role. Backed by /members/:id/grants (see routes/lpms_core.py).
function GrantsSection({ m }) {
  const { toast } = usePractice();
  const q = useAsync((signal) => pr.get(`/members/${m.id}/grants`, null, signal), [m.id]);
  const cq = useAsync((signal) => pr.get('/cases', { limit: 500 }, signal), []);
  const [rid, setRid] = useState('');
  const [level, setLevel] = useState('view');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const grants = q.data?.grants || [];
  const cases = cq.data?.cases || [];
  const grantedIds = new Set(grants.filter((g) => g.resource_type === 'lpms_case').map((g) => String(g.resource_id)));
  const pickable = cases.filter((c) => !grantedIds.has(String(c.id)));

  const add = async () => {
    if (!rid) { setErr('Choose a case to share.'); return; }
    setBusy(true); setErr('');
    try {
      await pr.post(`/members/${m.id}/grants`, { resource_type: 'lpms_case', resource_id: Number(rid), level });
      toast('Access granted'); setRid(''); q.reload();
    } catch (e) { setErr(doneWith(e)); } finally { setBusy(false); }
  };
  const remove = async (g) => {
    try {
      await pr.del(`/members/${m.id}/grants`, { resource_type: g.resource_type, resource_id: g.resource_id });
      toast('Access removed'); q.reload();
    } catch (e) { toast(doneWith(e), { tone: 'bad' }); }
  };

  return (
    <>
      <hr className="pr-sep" />
      <h4 className="pr-tabletitle">Granular access</h4>
      <p className="pr-note" style={{ marginTop: 0 }}>
        Give {m.name} access to a specific case on top of their role — for a case they would not normally see, or edit rights on one they can only view.
      </p>
      {!m.active ? (
        <p className="pr-note">Reactivate {m.name} to manage their access.</p>
      ) : (
        <>
          <ErrText>{err}</ErrText>
          <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap', marginBottom: 10 }}>
            <div style={{ flex: '1 1 200px' }}>
              <Field label="Case">
                <select className="dh-select" value={rid} onChange={(e) => setRid(e.target.value)} disabled={busy || !cases.length}>
                  <option value="">{cases.length ? 'Choose a case…' : 'No cases yet'}</option>
                  {pickable.map((c) => <option key={c.id} value={c.id}>{c.case_no ? `${c.case_no} — ` : ''}{c.title}</option>)}
                </select>
              </Field>
            </div>
            <div style={{ flex: '0 0 150px' }}>
              <Field label="Access">
                <select className="dh-select" value={level} onChange={(e) => setLevel(e.target.value)} disabled={busy}>
                  <option value="view">Can view</option>
                  <option value="edit">Can view & edit</option>
                </select>
              </Field>
            </div>
            <button type="button" className="dh-btn primary" onClick={add} disabled={busy || !rid}>{busy ? 'Granting…' : 'Grant'}</button>
          </div>
        </>
      )}
      {q.error ? <ErrText>Could not load current access.</ErrText> : null}
      {grants.length ? (
        <div className="pr-list" style={{ display: 'grid', gap: 6 }}>
          {grants.map((g) => (
            <div key={`${g.resource_type}:${g.resource_id}`} className="pr-item" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <span style={{ minWidth: 0 }}>
                <b style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{g.resource_title || `Case #${g.resource_id}`}</b>
                <span className="pr-muted" style={{ fontSize: 12 }}>{LEVEL_LABEL[g.level] || g.level}</span>
              </span>
              <button type="button" className="dh-btn ghost sm" onClick={() => remove(g)}>Remove</button>
            </div>
          ))}
        </div>
      ) : (!q.error && m.active ? <p className="pr-note" style={{ marginTop: 0 }}>No extra access granted. {m.name} sees only what their role allows.</p> : null)}
    </>
  );
}

function EditMember({ m, self, onClose, onSaved }) {
  const { meta, toast } = usePractice();
  const [f, setF] = useState({ name: m.name, phone: m.phone || '', role: m.role_key || m.role, active: m.active });
  const [pw, setPw] = useState('');
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const [confirmMfa, setConfirmMfa] = useState(false);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const save = async (e) => {
    e.preventDefault(); setBusy('save'); setErr('');
    try {
      const r = await pr.patch(`/members/${m.id}`, { ...f, phone: f.phone || null });
      toast(r.orphaned_cases ? `Saved. ${plural(r.orphaned_cases, 'open case')} still assigned to ${m.name} — reassign them.` : 'Saved', { ms: r.orphaned_cases ? 8000 : undefined });
      onSaved();
    } catch (e2) { setErr(doneWith(e2)); } finally { setBusy(''); }
  };
  const resetPw = async () => {
    if (pw.length < 8) { setErr('The new password must be at least 8 characters.'); return; }
    setBusy('pw'); setErr('');
    try { await pr.post(`/members/${m.id}/password`, { password: pw }); toast('Password changed. Share it with them in person; nothing was emailed.'); setPw(''); } catch (e2) { setErr(doneWith(e2)); } finally { setBusy(''); }
  };
  const resetMfa = async () => {
    setBusy('mfa');
    try { await pr.post(`/members/${m.id}/mfa-reset`); toast('Two-step sign-in reset'); setConfirmMfa(false); onSaved(); } catch (e2) { setErr(doneWith(e2)); setConfirmMfa(false); } finally { setBusy(''); }
  };
  return (
    <>
      <Modal title={`Edit ${m.name}`} onClose={busy ? () => {} : onClose}
        footer={(<><button type="button" className="dh-btn ghost" onClick={onClose} disabled={!!busy}>Close</button><button type="submit" form="pr-edit-member" className="dh-btn primary" disabled={!!busy}>{busy === 'save' ? 'Saving…' : 'Save changes'}</button></>)}>
        <form id="pr-edit-member" onSubmit={save} noValidate>
          <ErrText>{err}</ErrText>
          <div className="dh-row2"><Field label="Name"><input className="dh-input" value={f.name} onChange={set('name')} maxLength={120} /></Field><Field label="Phone"><input className="dh-input" value={f.phone} onChange={set('phone')} maxLength={30} /></Field></div>
          <Field label="Role" hint={roleHint(meta, f.role)}><select className="dh-select" value={f.role} onChange={set('role')}>{meta.roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}</select></Field>
          <div className="pr-switch"><div className="tx"><b>Active</b><span>{self ? 'You cannot deactivate yourself here.' : 'Inactive people cannot open the practice. Their history stays.'}</span></div><Toggle checked={f.active} onChange={(v) => setF((s) => ({ ...s, active: v }))} label="Active" disabled={self} /></div>
        </form>
        <hr className="pr-sep" />
        <h4 className="pr-tabletitle">Sign-in</h4>
        {m.managed ? (
          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <input className="dh-input" type="text" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="New password (8+ characters)" autoComplete="new-password" aria-label="New password" />
            <button type="button" className="dh-btn ghost" onClick={resetPw} disabled={!!busy}>{busy === 'pw' ? 'Saving…' : 'Set password'}</button>
          </div>
        ) : <p className="pr-note" style={{ marginTop: 0 }}>{m.name} had their own account before joining, so only they can change its password (“Forgot password” on the sign-in page).</p>}
        <div className="pr-actions">
          <span className="pr-pill">{m.mfa ? 'Two-step sign-in is on' : 'Two-step sign-in is off'}</span>
          {m.mfa ? <button type="button" className="dh-btn danger sm" onClick={() => setConfirmMfa(true)}>Reset two-step sign-in</button> : null}
        </div>
        {!self ? <GrantsSection m={m} /> : null}
      </Modal>
      {confirmMfa ? <Confirm title="Reset two-step sign-in?" danger confirmLabel="Reset" busy={busy === 'mfa'} onConfirm={resetMfa} onCancel={() => setConfirmMfa(false)}>{m.name} will be able to sign in with just a password until they set it up again. Do this only if they lost their phone and recovery codes.</Confirm> : null}
    </>
  );
}

const SORTS = {
  name: 'Name (A–Z)',
  role: 'Role',
  cases: 'Most active cases',
  seen: 'Recently seen',
};

function sortMembers(list, sort) {
  const by = [...list];
  if (sort === 'role') by.sort((a, b) => (a.role_label || '').localeCompare(b.role_label || '') || (a.name || '').localeCompare(b.name || ''));
  else if (sort === 'cases') by.sort((a, b) => (b.active_cases || 0) - (a.active_cases || 0) || (a.name || '').localeCompare(b.name || ''));
  else if (sort === 'seen') by.sort((a, b) => String(b.last_seen || '').localeCompare(String(a.last_seen || '')) || (a.name || '').localeCompare(b.name || ''));
  else by.sort((a, b) => (a.name || '').localeCompare(b.name || ''));
  return by;
}

export default function Team() {
  const { me, perms, reloadMembers } = usePractice();
  const senior = perms.manage_team;
  const q = useAsync((signal) => pr.get('/members', { all: senior }, signal), [senior]);
  const [add, setAdd] = useState(false);
  const [edit, setEdit] = useState(null);
  const [roles, setRoles] = useState(false);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [sort, setSort] = useState('name');
  const d = q.data;
  const refresh = () => { q.reload(); reloadMembers(); };
  const allMembers = d ? d.members : [];
  const roleLabels = [...new Set(allMembers.map((m) => m.role_label).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const match = (m) => {
    if (roleFilter && m.role_label !== roleFilter) return false;
    const s = search.trim().toLowerCase();
    if (!s) return true;
    return [m.name, m.email, m.phone, m.role_label].some((v) => (v || '').toLowerCase().includes(s));
  };
  const active = d ? sortMembers(d.members.filter((m) => m.active && match(m)), sort) : [];
  const inactive = d ? sortMembers(d.members.filter((m) => !m.active && match(m)), sort) : [];
  const activeTotal = d ? d.members.filter((m) => m.active).length : 0;
  const filtering = !!(search.trim() || roleFilter);

  const row = (m) => (
    <div key={m.id} className={`pr-member ${m.active ? '' : 'off'}`}>
      <Avatar name={m.name} large />
      <div style={{ minWidth: 0 }}>
        <div className="pr-title" style={{ fontSize: 15 }}>{m.name}{m.id === me.member.id ? <span className="pr-muted" style={{ fontWeight: 400 }}> (you)</span> : null}</div>
        <div className="pr-item meta" style={{ display: 'flex', padding: 0, border: 0 }}><span>{m.role_label}</span>{m.email ? <span>{m.email}</span> : null}{m.phone ? <span>{m.phone}</span> : null}</div>
        <div className="pr-actions" style={{ marginTop: 6 }}>
          {m.role !== 'staff' ? <span className="pr-pill">{plural(m.active_cases, 'active case')}</span> : null}
          {senior && m.last_seen ? <span className="pr-pill dim">seen {fmtAgo(m.last_seen)}</span> : null}
          {senior && m.mfa ? <span className="pr-pill good"><PIcon name="shield" />Two-step on</span> : null}
          {!m.active ? <span className="pr-pill dim">Inactive</span> : null}
        </div>
      </div>
      {senior ? <div className="pr-actions"><button type="button" className="dh-btn ghost sm" onClick={() => setEdit(m)}><PIcon name="edit" />Manage</button></div> : null}
    </div>
  );

  return (
    <>
      <PageHead title="Team" sub={senior ? 'Add juniors and office staff, set their roles, and manage their sign-in.' : 'Everyone in your practice.'}>
        {senior ? <button type="button" className="dh-btn ghost" onClick={() => setRoles(true)}><PIcon name="shield" />Manage roles</button> : null}
        {senior ? <button type="button" className="dh-btn primary" onClick={() => setAdd(true)}><PIcon name="plus" />Add member</button> : null}
      </PageHead>
      {!d ? (q.error ? <ErrorBox error={q.error} retry={q.reload} /> : <Loading />) : (
        <>
          {activeTotal > 1 ? (
            <div className="pr-toolbar" style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', margin: '0 0 12px' }}>
              <input className="dh-input" style={{ flex: '1 1 200px', minWidth: 160 }} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, email or role…" aria-label="Search team" />
              {roleLabels.length > 1 ? (
                <select className="dh-select" style={{ flex: '0 0 auto' }} value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)} aria-label="Filter by role">
                  <option value="">All roles</option>
                  {roleLabels.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              ) : null}
              <select className="dh-select" style={{ flex: '0 0 auto' }} value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort team">
                {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>Sort: {v}</option>)}
              </select>
              {filtering ? <button type="button" className="dh-btn ghost sm" onClick={() => { setSearch(''); setRoleFilter(''); }}>Clear</button> : null}
            </div>
          ) : null}
          {active.length ? <Card flush>{active.map(row)}</Card> : (
            <Card flush><p className="pr-note" style={{ margin: 12 }}>{filtering ? 'No members match your search.' : 'No active members.'}</p></Card>
          )}
          {inactive.length ? <Card title="Inactive" flush>{inactive.map(row)}</Card> : null}
        </>
      )}
      {add ? <AddMember onClose={() => setAdd(false)} onSaved={refresh} /> : null}
      {edit ? <EditMember m={edit} self={edit.id === me.member.id} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); refresh(); }} /> : null}
      {roles ? <RolesManager onClose={() => setRoles(false)} /> : null}
    </>
  );
}
