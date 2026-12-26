import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type VideoHTMLAttributes,
} from "react";

interface AdaptiveVideoProps extends Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> {
  hlsUrl?: string;
  fallbackSrc: string;
  onModeChange?: (mode: "hls-native" | "hls-js" | "mp4") => void;
}

/**
 * 全端自适应视频播放器：
 * 1) Safari / iOS 原生直播 2 秒 HLS 切片（application/vnd.apple.mpegurl）
 * 2) Chrome / Edge / Firefox 按需懒加载 hls.js（自动携带同源会话 Cookie 并兼容 302 CDN 边缘加速）
 * 3) 任意 HLS 不可用或异常时零感自动降级至 MP4（/stream-video 或 /video）
 */
export const AdaptiveVideo = forwardRef<HTMLVideoElement, AdaptiveVideoProps>(
  function AdaptiveVideo({ hlsUrl, fallbackSrc, onModeChange, onError, ...rest }, forwardedRef) {
    const innerRef = useRef<HTMLVideoElement | null>(null);
    const sourceKey = `${hlsUrl || ""}|${fallbackSrc}`;
    const [failedKey, setFailedKey] = useState("");
    const useFallback = failedKey === sourceKey;

    useImperativeHandle(forwardedRef, () => innerRef.current as HTMLVideoElement, []);

    useEffect(() => {
      const video = innerRef.current;
      if (!video) return;

      let destroyed = false;
      let hlsInstance: { destroy: () => void } | null = null;

      const applyFallback = () => {
        if (destroyed) return;
        onModeChange?.("mp4");
        if (video.getAttribute("src") !== fallbackSrc) {
          video.src = fallbackSrc;
        }
      };

      if (!hlsUrl || useFallback) {
        applyFallback();
        return;
      }

      // 1) Safari / iOS 原生支持 HLS
      if (video.canPlayType("application/vnd.apple.mpegurl")) {
        onModeChange?.("hls-native");
        video.src = hlsUrl;
        return;
      }

      // 2) Chrome / Edge / Firefox 懒加载 hls.js
      import("hls.js")
        .then((mod) => {
          if (destroyed) return;
          const Hls = mod.default;
          if (!Hls || !Hls.isSupported()) {
            applyFallback();
            return;
          }
          const hls = new Hls({
            lowLatencyMode: false,
            maxBufferLength: 30,
            maxMaxBufferLength: 60,
            backBufferLength: 30,
            startLevel: -1,
            abrEwmaDefaultEstimate: 2500000,
            capLevelToPlayerSize: false,
            fragLoadingMaxRetry: 4,
            manifestLoadingMaxRetry: 3,
            enableWorker: true,
            xhrSetup: (xhr: XMLHttpRequest, url: string) => {
              // 仅同源后台鉴权接口携带 Cookie；公开放映厅 (/api/public/*) 与跨源 R2/CDN 绝不带凭证，防止 302/CORS 拦截
              try {
                const target = new URL(url, window.location.href);
                xhr.withCredentials =
                  target.origin === window.location.origin &&
                  !target.pathname.startsWith("/api/public/");
              } catch {
                xhr.withCredentials = false;
              }
            },
          });
          hlsInstance = hls;
          hls.on(Hls.Events.ERROR, (_evt: unknown, data: { fatal?: boolean }) => {
            if (data?.fatal && !destroyed) {
              try {
                hls.destroy();
              } catch {
                // ignore
              }
              hlsInstance = null;
              setFailedKey(sourceKey);
            }
          });
          onModeChange?.("hls-js");
          hls.loadSource(hlsUrl);
          hls.attachMedia(video);
        })
        .catch(() => {
          applyFallback();
        });

      return () => {
        destroyed = true;
        if (hlsInstance) {
          try {
            hlsInstance.destroy();
          } catch {
            // ignore
          }
          hlsInstance = null;
        }
      };
    }, [hlsUrl, fallbackSrc, sourceKey, useFallback, onModeChange]);

    return (
      <video
        ref={innerRef}
        preload={rest.preload ?? "metadata"}
        {...rest}
        onError={(e) => {
          if (hlsUrl && !useFallback) {
            setFailedKey(sourceKey);
          }
          onError?.(e);
        }}
      />
    );
  }
);
