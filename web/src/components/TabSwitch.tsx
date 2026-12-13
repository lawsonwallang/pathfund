"use client";

import { useRef } from "react";

export interface Tab<T extends string> {
  id: T;
  label: string;
  count: number | null; // null: no count shown
}

/** A pill segmented control with tab semantics: arrow keys, Home and End move between tabs. */
export function TabSwitch<T extends string>({
  tabs,
  selected,
  onSelect,
  panelId,
}: {
  tabs: Tab<T>[];
  selected: T;
  onSelect: (id: T) => void;
  panelId: string;
}) {
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(event: React.KeyboardEvent, index: number) {
    const last = tabs.length - 1;
    const next: Record<string, number> = {
      ArrowRight: index === last ? 0 : index + 1,
      ArrowLeft: index === 0 ? last : index - 1,
      Home: 0,
      End: last,
    };
    const target = next[event.key];
    if (target === undefined) return;
    event.preventDefault();
    const tab = tabs[target];
    if (tab) onSelect(tab.id);
    buttons.current[target]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label="Match groups"
      className="inline-flex rounded-full border border-line p-1"
    >
      {tabs.map((tab, index) => {
        const active = tab.id === selected;
        return (
          <button
            key={tab.id}
            ref={(element) => {
              buttons.current[index] = element;
            }}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={active}
            aria-controls={panelId}
            tabIndex={active ? 0 : -1}
            onClick={() => onSelect(tab.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={`min-h-11 rounded-full px-3 text-sm whitespace-nowrap sm:px-4 ${
              active ? "bg-fg text-bg" : "text-muted hover:text-fg"
            }`}
          >
            {tab.label}
            {tab.count !== null && <span className="ml-1.5 font-mono text-xs">{tab.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
