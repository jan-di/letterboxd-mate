import { createElement, type ReactNode } from "react";

// The formatting a review may have (docs/spec/channels.md). The server already removes the rest;
// this is a second line of defence, and builds React elements instead of using innerHTML.
const ALLOWED = new Set(["b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "blockquote"]);

function convert(node: Node, key: string): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (!(node instanceof Element)) return null;
  const tag = node.tagName.toLowerCase();
  if (tag === "script" || tag === "style") return null;
  const children = Array.from(node.childNodes).map((c, i) => convert(c, `${key}.${i}`));
  if (tag === "br") return <br key={key} />;
  if (tag === "a") {
    const href = node.getAttribute("href") ?? "";
    if (!/^https?:\/\//i.test(href)) return <span key={key}>{children}</span>;
    return (
      <a key={key} href={href} target="_blank" rel="noreferrer noopener">
        {children}
      </a>
    );
  }
  if (ALLOWED.has(tag)) return createElement(tag, { key }, ...children);
  return <span key={key}>{children}</span>; // anything else: only its text
}

/** Text with the safe formatting markup of a review: bold, italic, links, quotes, ... Line
 * breaks in the text are kept (see the `.review` style). */
export function SafeHtml({ html }: { html: string }) {
  const doc = new DOMParser().parseFromString(html, "text/html"); // inert: nothing is executed
  return <>{Array.from(doc.body.childNodes).map((n, i) => convert(n, String(i)))}</>;
}
