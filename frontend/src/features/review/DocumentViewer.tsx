import { useEffect, useRef, useState } from 'react';
import { ErrorState, LoadingState, Tabs } from '../../design-system';
import { cn } from '../../lib/cn';
import type { ExtractedField, OcrPage } from './api';

function squash(s: string) {
  return s.replace(/\s+/g, ' ').trim().toLowerCase();
}

/** Loads the original file through the access-logged download endpoint and shows it inline. */
export function FilePreview({ url, contentType, title }: { url: string; contentType: string; title: string }) {
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let created: string | null = null;
    fetch(url, { credentials: 'same-origin', signal: controller.signal })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
      .then((blob) => {
        created = URL.createObjectURL(new Blob([blob], { type: contentType }));
        setObjectUrl(created);
      })
      .catch((e: unknown) => {
        if (!(e instanceof DOMException && e.name === 'AbortError')) setFailed(true);
      });
    return () => {
      controller.abort();
      if (created) URL.revokeObjectURL(created);
    };
  }, [url, contentType]);

  if (failed) return <ErrorState title="Document unavailable" description="The original file could not be loaded." />;
  if (!objectUrl) return <LoadingState compact label="Loading document" />;
  return contentType === 'application/pdf' ? (
    <iframe title={title} src={objectUrl} className="h-[70vh] w-full rounded-md border border-border bg-card" />
  ) : (
    <img src={objectUrl} alt={title} className="max-h-[70vh] w-full rounded-md border border-border object-contain" />
  );
}

/** Extracted text per page; the selected field's source line is highlighted. */
function TextView({ pages, selected }: { pages: OcrPage[]; selected: ExtractedField | null }) {
  const markRef = useRef<HTMLLIElement>(null);
  useEffect(() => {
    markRef.current?.scrollIntoView?.({ block: 'center' });
  }, [selected]);
  if (pages.length === 0)
    return <p className="p-4 text-body text-ink-secondary">No text could be read from this document.</p>;
  const target = selected?.evidence_text ? squash(selected.evidence_text) : null;
  let marked = false;
  return (
    <div className="flex max-h-[70vh] flex-col gap-4 overflow-auto rounded-md border border-border bg-card p-4">
      {pages.map((p) => (
        <section key={p.page_no} aria-label={`Page ${p.page_no} text`}>
          <h3 className="mb-1 text-meta text-ink-secondary">
            Page {p.page_no} · language {p.language} · text confidence {Math.round(p.confidence * 100)}%
          </h3>
          <ol className="flex flex-col gap-0.5 font-mono text-meta text-ink">
            {p.lines.map((line, i) => {
              const hit = !marked && !!target && selected?.page === p.page_no && squash(line.text).includes(target);
              if (hit) marked = true;
              return (
                <li
                  key={i}
                  ref={hit ? markRef : undefined}
                  className={cn('whitespace-pre-wrap rounded px-1', hit && 'bg-status-review-bg outline outline-2 outline-status-review')}
                >
                  {hit ? <mark className="bg-transparent text-ink">{line.text}</mark> : line.text}
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </div>
  );
}

export function DocumentViewer({
  fileUrl,
  contentType,
  title,
  pages,
  selected,
  tab,
  onTabChange,
}: {
  fileUrl: string;
  contentType: string;
  title: string;
  pages: OcrPage[];
  selected: ExtractedField | null;
  tab: string;
  onTabChange: (tab: string) => void;
}) {
  return (
    <Tabs
      label="Document views"
      value={tab}
      onValueChange={onTabChange}
      items={[
        { value: 'document', label: 'Document', content: <FilePreview url={fileUrl} contentType={contentType} title={title} /> },
        { value: 'text', label: 'Extracted text', content: <TextView pages={pages} selected={selected} /> },
      ]}
    />
  );
}
