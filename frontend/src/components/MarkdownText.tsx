"use client";

import React from "react";

function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-bold text-[#0D0F12]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="font-mono-term border border-[#D8DCE3] bg-[#F4F5F7] px-1.5 py-0.5 text-[12px] text-[#0047FF]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export function MarkdownText({ content }: { content: string }) {
  const lines = content.split("\n");
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];

  const flushList = (key: string) => {
    if (!listItems.length) return;
    blocks.push(
      <ul key={key} className="my-2.5 space-y-1.5 pl-4">
        {listItems.map((item, i) => (
          <li key={i} className="relative pl-1 text-[14px] leading-[1.66] text-[#2A2F38]">
            <span className="absolute -left-3.5 top-[0.65em] h-1.5 w-1.5 bg-[#0047FF]" />
            {renderInline(item)}
          </li>
        ))}
      </ul>,
    );
    listItems = [];
  };

  lines.forEach((rawLine, idx) => {
    const line = rawLine.trim();
    if (!line) {
      flushList(`list-${idx}`);
      return;
    }
    if (line.startsWith("### ")) {
      flushList(`list-${idx}`);
      blocks.push(
        <h4
          key={idx}
          className="font-mono-term mt-4 mb-1.5 text-[11px] font-bold uppercase tracking-[0.08em] text-[#0047FF]"
        >
          {renderInline(line.slice(4))}
        </h4>,
      );
      return;
    }
    if (line.startsWith("## ") || line.startsWith("# ")) {
      flushList(`list-${idx}`);
      const txt = line.replace(/^#+\s+/, "");
      blocks.push(
        <h3 key={idx} className="mt-4 mb-1.5 text-[17px] font-bold tracking-[-0.02em] text-[#0D0F12]">
          {renderInline(txt)}
        </h3>,
      );
      return;
    }
    if (line.startsWith("- ") || line.startsWith("* ")) {
      listItems.push(line.slice(2));
      return;
    }
    flushList(`list-${idx}`);
    blocks.push(
      <p key={idx} className="my-2 text-[14px] leading-[1.68] text-[#2A2F38]">
        {renderInline(line)}
      </p>,
    );
  });
  flushList("list-end");

  return <div className="space-y-0.5">{blocks}</div>;
}
