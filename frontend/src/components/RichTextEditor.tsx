import React, { useRef, useEffect } from 'react';
import { Bold, Italic, Underline, List, ListOrdered, Link as LinkIcon } from 'lucide-react';

const ALLOWED_TAGS = new Set(['B', 'STRONG', 'I', 'EM', 'U', 'UL', 'OL', 'LI', 'P', 'BR', 'A', 'DIV']);

/**
 * Strict DOM-based HTML allowlist sanitizer to prevent XSS when storing or rendering
 * formatted clarification text. Strips all scripts, event handlers, and unsafe URLs.
 */
export function sanitizeRichHtml(dirty: string): string {
  if (!dirty) return '';
  if (typeof window === 'undefined' || typeof DOMParser === 'undefined') {
    return dirty.replace(/<[^>]*>/g, '');
  }
  const parser = new DOMParser();
  const doc = parser.parseFromString(`<div>${dirty}</div>`, 'text/html');
  const root = doc.body.firstElementChild;
  if (!root) return '';

  const cleanNode = (node: Node): Node | null => {
    if (node.nodeType === Node.TEXT_NODE) {
      return document.createTextNode(node.textContent || '');
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
      return null;
    }
    const el = node as HTMLElement;
    const tag = el.tagName.toUpperCase();

    if (!ALLOWED_TAGS.has(tag)) {
      const frag = document.createDocumentFragment();
      Array.from(el.childNodes).forEach((child) => {
        const cleaned = cleanNode(child);
        if (cleaned) frag.appendChild(cleaned);
      });
      return frag;
    }

    const out = document.createElement(tag === 'DIV' ? 'p' : tag.toLowerCase());
    if (tag === 'A') {
      const rawHref = (el.getAttribute('href') || '').trim();
      if (/^https?:\/\//i.test(rawHref) || /^mailto:/i.test(rawHref)) {
        out.setAttribute('href', rawHref);
        out.setAttribute('target', '_blank');
        out.setAttribute('rel', 'noopener noreferrer');
        out.className = 'text-sky-700 underline hover:text-sky-900';
      }
    }

    Array.from(el.childNodes).forEach((child) => {
      const cleaned = cleanNode(child);
      if (cleaned) out.appendChild(cleaned);
    });
    return out;
  };

  const outContainer = document.createElement('div');
  Array.from(root.childNodes).forEach((child) => {
    const cleaned = cleanNode(child);
    if (cleaned) outContainer.appendChild(cleaned);
  });
  return outContainer.innerHTML;
}

export function stripHtmlToText(html: string): string {
  if (!html) return '';
  if (typeof DOMParser === 'undefined') return html.replace(/<[^>]*>/g, '').trim();
  const doc = new DOMParser().parseFromString(html, 'text/html');
  return (doc.body.textContent || '').trim();
}

interface RichTextEditorProps {
  value: string;
  onChange: (html: string) => void;
  placeholder?: string;
}

export const RichTextEditor: React.FC<RichTextEditorProps> = ({
  value,
  onChange,
  placeholder = 'Write your clarification...',
}) => {
  const editorRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (editorRef.current && editorRef.current.innerHTML !== value) {
      editorRef.current.innerHTML = sanitizeRichHtml(value);
    }
  }, [value]);

  const exec = (cmd: string, arg?: string) => {
    editorRef.current?.focus();
    document.execCommand(cmd, false, arg);
    if (editorRef.current) {
      onChange(sanitizeRichHtml(editorRef.current.innerHTML));
    }
  };

  const handleInsertLink = () => {
    const url = window.prompt('Enter URL (must start with https:// or http://):', 'https://');
    if (!url) return;
    const trimmed = url.trim();
    if (!/^https?:\/\//i.test(trimmed)) {
      window.alert('Only http:// or https:// links are permitted.');
      return;
    }
    exec('createLink', trimmed);
  };

  const btnClass =
    'p-1.5 rounded hover:bg-slate-200 text-slate-700 transition-colors';

  return (
    <div className="border border-slate-300 rounded-lg overflow-hidden bg-white focus-within:ring-2 focus-within:ring-[#0C1728]">
      <div className="flex flex-wrap items-center gap-1 px-2.5 py-1.5 bg-slate-50 border-b border-slate-200">
        <button type="button" onClick={() => exec('bold')} className={btnClass} title="Bold" aria-label="Bold">
          <Bold className="w-3.5 h-3.5" />
        </button>
        <button type="button" onClick={() => exec('italic')} className={btnClass} title="Italic" aria-label="Italic">
          <Italic className="w-3.5 h-3.5" />
        </button>
        <button type="button" onClick={() => exec('underline')} className={btnClass} title="Underline" aria-label="Underline">
          <Underline className="w-3.5 h-3.5" />
        </button>
        <div className="w-px h-4 bg-slate-300 mx-1" />
        <button type="button" onClick={() => exec('insertUnorderedList')} className={btnClass} title="Bullet List" aria-label="Bullet List">
          <List className="w-3.5 h-3.5" />
        </button>
        <button type="button" onClick={() => exec('insertOrderedList')} className={btnClass} title="Numbered List" aria-label="Numbered List">
          <ListOrdered className="w-3.5 h-3.5" />
        </button>
        <div className="w-px h-4 bg-slate-300 mx-1" />
        <button type="button" onClick={handleInsertLink} className={btnClass} title="Insert Link" aria-label="Insert Link">
          <LinkIcon className="w-3.5 h-3.5" />
        </button>
      </div>

      <div
        ref={editorRef}
        contentEditable
        suppressContentEditableWarning
        data-placeholder={placeholder}
        onInput={() => {
          if (editorRef.current) {
            onChange(sanitizeRichHtml(editorRef.current.innerHTML));
          }
        }}
        className="min-h-[120px] max-h-[260px] overflow-y-auto px-3 py-2.5 text-sm text-slate-800 focus:outline-none [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_a]:text-sky-700 [&_a]:underline"
      />
    </div>
  );
};

export const SafeRichText: React.FC<{ content?: string | null; className?: string }> = ({
  content,
  className = '',
}) => {
  if (!content) return null;
  const safeHtml = sanitizeRichHtml(content);
  return (
    <div
      className={`text-xs text-slate-800 leading-relaxed [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_a]:text-sky-700 [&_a]:underline [&_p]:mb-1 ${className}`}
      dangerouslySetInnerHTML={{ __html: safeHtml }}
    />
  );
};
