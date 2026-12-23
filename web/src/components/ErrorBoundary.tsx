import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

const CHUNK_RELOAD_KEY = "filmkit_chunk_reload_ts";

function isStaleChunkError(err: Error | null | undefined): boolean {
  const msg = String(err?.message || "").toLowerCase();
  return (
    msg.includes("failed to fetch dynamically imported module") ||
    msg.includes("importing a module script failed") ||
    msg.includes("error loading dynamically imported module") ||
    msg.includes("loading chunk") ||
    msg.includes("loading css chunk")
  );
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      message: error?.message || "界面渲染出现未预期异常",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[filmkit] UI render error:", error, info.componentStack);
    // 站点发版切换静态分片时，若浏览器仍持有旧版入口，自动无感刷新一次拉取最新资源
    if (isStaleChunkError(error)) {
      try {
        const last = Number(window.sessionStorage.getItem(CHUNK_RELOAD_KEY) || "0");
        if (!last || Date.now() - last > 15000) {
          window.sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()));
          window.location.reload();
        }
      } catch {
        // 忽略受限存储环境
      }
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-[100dvh] w-full items-center justify-center bg-[#0A0A0D] p-6 text-[#F6F4EF]">
          <div className="w-full max-w-md space-y-3 rounded-xl border border-[#2B2B38] bg-[#121218] p-6">
            <h2 className="text-base font-semibold text-[#F6F4EF]">页面加载遇到临时波动</h2>
            <p className="break-words font-mono text-xs text-[#9E9EAE]">{this.state.message}</p>
            <div className="flex items-center gap-2 pt-2">
              <button
                type="button"
                onClick={() => this.setState({ hasError: false, message: "" })}
                className="rounded-md bg-[#E12D39] px-4 py-2 text-xs font-semibold text-[#F6F4EF] hover:bg-[#C81E2B]"
              >
                重试恢复
              </button>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="rounded-md border border-[#2F2F3E] bg-[#181822] px-4 py-2 text-xs text-[#E4E2DC] hover:border-[#525268]"
              >
                刷新页面
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
