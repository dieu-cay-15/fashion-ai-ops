"use client";

import React from "react";

export default function RichMessageText({ text, dark = false }: { text: string; dark?: boolean }) {
  if (!text) return null;
  const lines = text.split("\n");
  return (
    <div className="space-y-1">
      {lines.map((line, lineIdx) => {
        const tokens = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
        return (
          <div key={lineIdx} className="min-h-[1em]">
            {tokens.map((tok, i) => {
              if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
                return (
                  <strong key={i} className="font-bold">
                    {tok.slice(2, -2)}
                  </strong>
                );
              }
              if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
                return (
                  <code
                    key={i}
                    className={`rounded px-1 py-0.5 font-mono text-[11px] ${
                      dark ? "bg-white/20 text-white" : "bg-slate-200/80 text-indigo-800"
                    }`}
                  >
                    {tok.slice(1, -1)}
                  </code>
                );
              }
              return <React.Fragment key={i}>{tok}</React.Fragment>;
            })}
          </div>
        );
      })}
    </div>
  );
}
