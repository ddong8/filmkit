import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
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
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-[100dvh] w-full items-center justify-center bg-zinc-950 p-6 text-zinc-100">
          <div className="w-full max-w-md space-y-3 rounded-2xl border border-red-900/70 bg-zinc-900 p-6">
            <h2 className="text-base font-semibold text-red-300">工作台界面遇到异常</h2>
            <p className="break-words font-mono text-xs text-zinc-400">{this.state.message}</p>
            <div className="flex items-center gap-2 pt-2">
              <button
                type="button"
                onClick={() => this.setState({ hasError: false, message: "" })}
                className="rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-blue-500"
              >
                重试恢复
              </button>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="rounded-lg border border-zinc-700 px-3.5 py-2 text-xs text-zinc-300 hover:border-zinc-500"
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
