import { useRef, useState, type PointerEvent } from 'react';
import { cn } from '../../lib/cn';
import { KIND_STYLE, REGION_KIND_LABEL, type Region } from './api';

type Box = Pick<Region, 'x' | 'y' | 'w' | 'h'>;

const clamp = (v: number) => Math.min(Math.max(v, 0), 1);
const pct = (v: number) => `${(v * 100).toFixed(2)}%`;

/**
 * A reference page with its comparison areas outlined. With ``onDraw`` a new area is drawn by
 * dragging on the page (areas can also be added and edited with the form controls next to it).
 */
export function RegionCanvas({
  src,
  alt,
  regions,
  selected,
  onSelect,
  onDraw,
}: {
  src: string;
  alt: string;
  regions: Region[];
  selected?: number | null;
  onSelect?: (index: number) => void;
  onDraw?: (box: Box) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [start, setStart] = useState<{ x: number; y: number } | null>(null);
  const [draft, setDraft] = useState<Box | null>(null);

  const point = (e: PointerEvent) => {
    const r = ref.current?.getBoundingClientRect();
    if (!r || r.width === 0) return { x: 0, y: 0 };
    return {
      x: clamp((e.clientX - r.left) / r.width),
      y: clamp((e.clientY - r.top) / r.height),
    };
  };
  const box = (a: { x: number; y: number }, b: { x: number; y: number }): Box => ({
    x: Math.min(a.x, b.x),
    y: Math.min(a.y, b.y),
    w: Math.abs(a.x - b.x),
    h: Math.abs(a.y - b.y),
  });

  return (
    <div
      ref={ref}
      className={cn('relative touch-none select-none overflow-hidden rounded-md border border-border bg-card', onDraw && 'cursor-crosshair')}
      onPointerDown={(e) => {
        if (!onDraw || (e.target as HTMLElement).closest('button')) return;
        (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
        const p = point(e);
        setStart(p);
        setDraft({ ...p, w: 0, h: 0 });
      }}
      onPointerMove={(e) => start && setDraft(box(start, point(e)))}
      onPointerUp={(e) => {
        if (!start || !onDraw) return;
        const b = box(start, point(e));
        setStart(null);
        setDraft(null);
        if (b.w > 0.01 && b.h > 0.008) onDraw(b);
      }}
    >
      <img src={src} alt={alt} className="block h-auto w-full" draggable={false} />
      {regions.map((r, i) => (
        <button
          key={`${r.label}-${i}`}
          type="button"
          aria-label={`${r.label} (${REGION_KIND_LABEL[r.kind]})`}
          aria-pressed={onSelect ? selected === i : undefined}
          onClick={() => onSelect?.(i)}
          className={cn(
            'focus-ring absolute border-2 bg-transparent',
            KIND_STYLE[r.kind],
            selected === i && 'border-[3px] bg-blue/10',
            !onSelect && 'cursor-default',
          )}
          style={{
            left: pct(r.x),
            top: pct(r.y),
            width: pct(r.w),
            height: pct(r.h),
          }}
        >
          <span
            className={cn(
              'absolute left-0 whitespace-nowrap rounded-sm bg-card/90 px-1 text-[11px] font-semibold leading-4',
              r.y < 0.03 ? 'top-full mt-0.5' : '-top-0.5 -translate-y-full',
            )}
          >
            {r.label}
          </span>
        </button>
      ))}
      {draft && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute border-2 border-dashed border-blue bg-blue/10"
          style={{
            left: pct(draft.x),
            top: pct(draft.y),
            width: pct(draft.w),
            height: pct(draft.h),
          }}
        />
      )}
    </div>
  );
}
