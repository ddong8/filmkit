import { useEffect, useState } from "react";
import { Plus, Shield, Trash2, Users } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type StudioUser } from "../../api/studio";

interface Props {
  onUnauthorized: () => void;
}

export function TeamUsersPanel({ onUnauthorized }: Props) {
  const [users, setUsers] = useState<StudioUser[]>([]);
  const [forbidden, setForbidden] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "editor" | "viewer">("editor");
  const [tenantId, setTenantId] = useState("default");
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const load = async () => {
    try {
      const r = await studioApi.listUsers();
      setUsers(r.users || []);
      setForbidden(false);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setForbidden(true);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (forbidden) return null;

  const handleCreate = async () => {
    if (!username.trim() || !password.trim()) return;
    setNotice(null);
    try {
      await studioApi.createUser({
        username: username.trim(),
        display_name: displayName.trim() || username.trim(),
        password,
        role,
        tenant_id: tenantId.trim() || "default",
      });
      setUsername("");
      setDisplayName("");
      setPassword("");
      setShowAdd(false);
      await load();
      setNotice({ text: "团队成员账号已创建，可直接使用用户名和密码登录", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "创建账号失败", ok: false });
    }
  };

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          <Users className="h-4 w-4 text-blue-400" />
          多租户团队与角色权限管理（RBAC）
        </div>
        <button
          type="button"
          onClick={() => setShowAdd((v) => !v)}
          className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
        >
          <Plus className="h-3.5 w-3.5" />
          新增团队账号
        </button>
      </div>

      <p className="text-xs leading-relaxed text-slate-400">
        支持按租户（tenant_id）隔离项目资产，并区分 admin（全权管理）、editor（本租户创作与出片）、viewer（只读审片下载）三档角色；同时完整保留原有管理员口令与 SSO 反代头登录。
      </p>

      {showAdd && (
        <div className="grid grid-cols-1 gap-2.5 rounded-lg border border-blue-900/60 bg-slate-950 p-3 text-xs [&>*]:min-w-0 sm:grid-cols-3">
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="用户名（英文/数字，如 editor01）"
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
          />
          <input
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="显示姓名（如 剪辑师小王）"
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="初始密码（至少 6 位）"
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
          />
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as "admin" | "editor" | "viewer")}
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
          >
            <option value="editor">编辑者 editor（创作与渲染）</option>
            <option value="viewer">审片员 viewer（只读预览）</option>
            <option value="admin">管理员 admin（全租户管理）</option>
          </select>
          <input
            value={tenantId}
            onChange={(e) => setTenantId(e.target.value)}
            placeholder="租户空间 ID（默认 default）"
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
          />
          <button
            type="button"
            onClick={handleCreate}
            className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500"
          >
            创建账号
          </button>
        </div>
      )}

      {notice && (
        <div className={`text-xs ${notice.ok ? "text-emerald-400" : "text-rose-400"}`}>
          {notice.text}
        </div>
      )}

      {users.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 p-3 text-center text-xs text-slate-500">
          当前仅启用管理员单口令登录；新增团队账号后即自动开启多租户协作。
        </div>
      ) : (
        <div className="space-y-1.5">
          {users.map((u) => (
            <div
              key={u.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Shield className="h-3.5 w-3.5 text-blue-400" />
                <span className="font-semibold text-slate-100">{u.display_name}</span>
                <span className="font-mono text-slate-400">@{u.username}</span>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-amber-300">
                  {u.role}
                </span>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                  租户:{u.tenant_id}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={u.active}
                    onChange={async (e) => {
                      await studioApi.patchUser(u.id, { active: e.target.checked });
                      await load();
                    }}
                    className="h-3.5 w-3.5 accent-blue-500"
                  />
                  启用
                </label>
                <button
                  type="button"
                  onClick={async () => {
                    await studioApi.deleteUser(u.id);
                    await load();
                  }}
                  className="rounded border border-slate-700 bg-slate-900 p-1 text-rose-300 hover:border-rose-500"
                  title="删除账号"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
