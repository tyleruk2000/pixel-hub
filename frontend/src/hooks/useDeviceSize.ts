import { useEffect, useState, type RefObject } from "react";

export interface DeviceSize {
  /** Content box in device pixels. */
  readonly width: number;
  readonly height: number;
  readonly devicePixelRatio: number;
}

/** Tracks an element's content box in physical pixels (exact where the browser reports it). */
export function useDeviceSize(ref: RefObject<HTMLElement | null>): DeviceSize | null {
  const [size, setSize] = useState<DeviceSize | null>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return;
      const dpr = window.devicePixelRatio || 1;
      const approxWidth = Math.round(entry.contentRect.width * dpr);
      const approxHeight = Math.round(entry.contentRect.height * dpr);
      // The exact size is missing in Safari, and wrong under some emulated
      // pixel ratios; trust it only when it agrees with the rounded CSS box.
      const exact = "devicePixelContentBoxSize" in entry ? entry.devicePixelContentBoxSize[0] : undefined;
      const agrees =
        exact !== undefined && Math.abs(exact.inlineSize - approxWidth) <= 1 && Math.abs(exact.blockSize - approxHeight) <= 1;
      const width = agrees ? exact.inlineSize : approxWidth;
      const height = agrees ? exact.blockSize : approxHeight;
      setSize((prev) =>
        prev?.width === width && prev.height === height && prev.devicePixelRatio === dpr
          ? prev
          : { width, height, devicePixelRatio: dpr },
      );
    });
    try {
      observer.observe(element, { box: "device-pixel-content-box" });
    } catch {
      observer.observe(element);
    }
    return () => {
      observer.disconnect();
    };
  }, [ref]);

  return size;
}
