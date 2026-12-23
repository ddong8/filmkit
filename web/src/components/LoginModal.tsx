import { useState, type FormEvent } from "react";
import { ArrowLeft, Lock } from "lucide-react";

interface LoginModalProps {
  onLogin: (password: string, username?: string) => Promise<void>;
  onBackHome?: () => void;
}

export function LoginModal({ onLogin, onBackHome }: LoginModalProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await onLogin(password, username.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#08080B]/92 p-4 backdrop-blur-sm">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-sm rounded-xl border border-[#24242F] bg-[#121218] p-6 shadow-2xl"
      >
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-[#E12D39]/15 text-[#E12D39]">
            <Lock className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-[#F6F4EF]">原帧影院 · 制作中心</h2>
            <p className="text-xs text-[#9494A4]">管理员可直接输入口令，团队成员请填用户名与密码</p>
          </div>
        </div>

        <div className="space-y-2.5">
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="用户名（选填，留空为管理员口令登录）"
            autoComplete="username"
            className="w-full rounded-md border border-[#2A2A36] bg-[#0B0B10] px-3 py-2.5 text-sm text-[#F6F4EF] placeholder-[#727282] outline-none transition-colors duration-150 focus:border-[#E12D39]"
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="访问口令 / 密码"
            autoComplete="current-password"
            className="w-full rounded-md border border-[#2A2A36] bg-[#0B0B10] px-3 py-2.5 text-sm text-[#F6F4EF] placeholder-[#727282] outline-none transition-colors duration-150 focus:border-[#E12D39]"
          />
        </div>

        {error && <p className="mt-2.5 text-xs text-red-400">{error}</p>}

        <button
          type="submit"
          disabled={busy || !password}
          className="mt-4 w-full rounded-md bg-[#E12D39] px-4 py-2.5 text-sm font-semibold text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B] disabled:opacity-50"
        >
          {busy ? "验证中…" : "进入制作中心"}
        </button>

        {onBackHome && (
          <button
            type="button"
            onClick={onBackHome}
            className="mt-3 inline-flex w-full items-center justify-center gap-1.5 py-2 text-xs font-medium text-[#9A9AA8] transition-colors duration-150 hover:text-[#F6F4EF]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>返回短剧放映主页</span>
          </button>
        )}
      </form>
    </div>
  );
}
